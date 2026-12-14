# Task sfl report: security fixes P-FL (FL-1 to FL-6)

Worktree `.worktrees/sv2-sfl`, branch `feat/studio-v2-sfl`, base `38ee22fa`. Not pushed, not merged.
`runs/orchestrator.py` was not touched.

## Commits

- `34514c02` fix(engine): text model revision must be a commit sha; load safetensors only (FL-1)
- `2d287494` fix(api): bound compressed uploads, sniff Excel type, purge plot cache (FL-2, FL-3, FL-5, FL-6)
- `961c339d` fix(api): validate the whole restore archive before wiping; restore atomically (FL-4)
- `ac899bc6` docs: release notes for the P-FL security fixes

## Findings fixed

| Finding | Fix | Where |
|---|---|---|
| FL-1 text model revision | `revision` must be empty (default branch, resolved to a commit at fit) or a full 40-char lowercase commit sha. Branches, tags and `refs/pr/*` are refused in `validate_params` and again in `SentenceEmbeddingTransformer.fit`. Weights load with `model_kwargs={"use_safetensors": True}`; `PYCARET_TEXT_MODEL_ALLOW_PICKLE_WEIGHTS=1` lifts it for older models. Card copy updated in en + es (`hyperparams.json` both locales and `scripts/hyperparams.es-memory.json`). | `packages/engine/pycaret/steps/_sentence_embeddings.py`, `steps/text.py` |
| FL-2 decompression bombs and event-loop parsing | CSV / Excel / Parquet upload parsing runs through `run_in_threadpool`. The Parquet route reads only the footer (columns, row count). New `datasources/tabular_limits.py` checks the `.xlsx` zip directory and the Parquet footer against `upload_max_decompressed_bytes` (default 1 GiB, 413). Batch input (`batch_predictions.read_frame`) gets the same check plus `batch_max_rows` (1,000,000) and `batch_max_columns` (5,000). | `api/data_sources.py`, `batch_predictions.py`, `config.py` |
| FL-3 temp pickles | `_load_pipeline_artifact` loads object-store artifacts from `BytesIO`; no temp file. | `api/plots.py` |
| FL-4 admin restore | Whole archive validated before any change: only `database.json` plus regular files under `artifacts/`; links and special files, absolute / `..` / backslash / drive-letter names, and case-insensitive duplicates are refused; total size against `restore_max_bytes` (default 50 GiB, 413); free disk space checked (507); `database.json` must be `{known_table: [rows with known columns]}`. Artifacts are extracted into `artifact_dir/.restore-<id>` with a resolve-and-contain check and byte counts checked against the header. The DB delete (now children first) and reload run in one transaction. The artifact dir is swapped by renaming its children (this works on a mount point), and `_ArtifactSwap.undo` reverses exactly the moves made. Any failure rolls back both the DB and the files. The upload is read from Starlette's spool file instead of memory. Backups skip the transient dirs. ISO date strings are coerced back to `datetime`/`date`; without that a backup did not round-trip on SQLite. | `api/backup.py` |
| FL-5 Excel extension | The stored extension comes from magic bytes: zip gives `.xlsx`, OLE2 gives `.xls`, anything else is a 400. The client filename is ignored. | `api/data_sources.py` |
| FL-6 anomaly-plot cache | New `storage/plot_cache.py`. After commit, deleting a trial, experiment or project purges `plot-cache/<trial_id>/`. Workspace and account deletion are covered through `collect_workspace_objects` and `purge_objects`, using a `plot-cache:<trial_id>` pseudo-URI, so `workspaces.py` and `auth.py` are unchanged. Writes evict the least recently written entries past `plot_cache_max_bytes` (default 512 MiB) and remove emptied dirs. | `api/plots.py`, `api/trials.py`, `api/experiments.py`, `api/projects.py`, `storage/purge.py` |

## Tests (TDD: each new test was run red before its fix)

- Engine `packages/engine/tests/test_steps_sentence_embeddings.py` + `test_steps_text.py`: 56 passed, 2 skipped (real-model tests; nothing downloaded, `sentence_transformers` faked). Before the fix: 10 failed.
- `services/api/tests/test_security_file_handling.py` (new, 16 tests: FL-2, FL-3, FL-5, FL-6). Before the fix: 14 failed. After: 16 passed.
- `services/api/tests/test_backup_restore.py` (new, 19 tests: FL-4). Before the fix: 19 failed. After: 19 passed.
- Regression, run two files at a time with `PYCARET_TEST_TIMEOUT_FACTOR=3`; all passed:
  - security_file_handling + data_sources_uploads_api: 22
  - batch_predictions + plots_endpoints: 27
  - account + project_roles: 56
  - upload_object_store + quickstart_sample: 26
  - api + signup: 37
- `ruff check` passes. `ruff format --check` flags only one file, the existing migration `20261111_1500_3c8f1a9d27b4_add_external_deployments.py`, which this package did not touch.
- Not run here: the web vitest suite, after the i18n JSON copy change (a one-string edit per locale; keys unchanged).

## Notes / open items

- **Merge overlap with sdc.** `api/data_sources.py` (upload routes; sdc edits `register_connector` and the CSV read error), `api/plots.py` (`_load_pipeline_artifact` and the cache; sdc edits `_load_dataset_frame`) and `storage/purge.py` (end of `collect_workspace_objects` and the top of the `purge_objects` loop; sdc edits the DataSource loop). The hunks are separate, but expect textual conflicts near them.
- **Release-notes conflicts.** Lines are under the Studio v2 block, after the P7 plot-cache line, tagged `FIXED`, `SECURITY`. Other packages may have inserted lines at the same spot.
- **Behaviour change (FL-1).** A saved spec whose `revision` is a branch or tag (for example `main`) now fails validation. It must be cleared or set to a commit sha. Pipelines that are already fitted keep their pinned `revision_`.
- **Behaviour change (FL-1).** Models without `safetensors` weights now need `PYCARET_TEXT_MODEL_ALLOW_PICKLE_WEIGHTS=1`. Both default models ship safetensors.
- **FL-2 residual risk.** The Parquet "decompressed" figure is the footer's `total_byte_size` (encoded, uncompressed pages). Dictionary-encoded strings can still expand further when pandas decodes them. For batch input this is bounded by the row and column caps.
- **New settings, all with safe defaults.** `upload_max_decompressed_bytes`, `batch_max_rows`, `batch_max_columns`, `plot_cache_max_bytes`, `restore_max_bytes`.
- **Not done.** No orphan sweep for cache dirs whose trials were removed by paths other than these routes. No such path exists today; the size cap bounds any leftovers.

## Fix round 1 (review `task-sfl-review.md`)

Commits:
- `d8bf86e3` fix(engine): empty text-model revision means the allowlist's pinned commit (FL-1 round 1)
- `7c2b5b0e` fix(api): restore caps database.json and member count, reports failed rollbacks, sweeps stale dirs (FL-4 round 1). This commit also carries the release notes.

1. **Restore bounds.**
   - New settings `restore_max_database_bytes` (default 1 GiB) and `restore_max_members` (default 100,000).
   - `_validate_archive` walks headers with `tf.next()` and stops at the member cap, instead of calling `getmembers()`.
   - An oversized `database.json` is refused with a 413 from its header size, before `_read_dump` runs.
2. **FL-1 saved specs (controller ruling).**
   - `DEFAULT_PINNED_REVISIONS` pins the built-in models:
     - all-MiniLM-L6-v2 at `1110a243…4d41`, the same commit as the local HF cache;
     - paraphrase-multilingual-MiniLM-L12-v2 at `e8f8c211…5f42`.
   - Both shas came from a single Hub metadata lookup (no model download), and both commits ship `model.safetensors`.
   - `PYCARET_TEXT_MODEL_ALLOWLIST` accepts `id@sha`.
   - An empty revision maps to the pin (`effective_revision`). It is deterministic and never resolved to a branch, so `fit` no longer contacts the Hub. `resolve_revision`, `_hub_commit` and `HUB_LOOKUP_TIMEOUT_S` were removed.
   - A Hub model with no pin needs a sha; local paths need none.
   - Branch or tag names get: "looks like a branch or tag name … Pick a full 40-character commit sha … or leave it empty to use the revision pinned for this model".
   - Data migration `c4e7a2d9b1f3` (down `492abec9d229`; the single head afterwards) blanks `""`, `main` and `master`, case- and whitespace-insensitive. It rewrites:
     - `pipeline_specs.steps_json` and `pipeline_templates.steps_json`;
     - `pipeline_spec_steps` in queued or pending `runs.snapshot` and `jobs.payload`.
   - Finished runs are history and are left alone. Other names are left as they are and rejected at validation. Downgrade is a no-op.
   - UI copy is updated in en and es.
3. **Rollback honesty and sweep.**
   - `_ArtifactSwap.undo` now returns the items it could not restore.
   - When that list is non-empty, the response is a 500: "restore failed and the artifact rollback was incomplete … pre-restore files are kept in .previous-<id> … (deleted after 24 hours)". The DB is still rolled back. `.previous-*` is kept only when items are stuck.
   - Every restore first deletes `.restore-*` and `.previous-*` directories older than 24 h (`TRANSIENT_MAX_AGE_S`).
   - This is documented in the `backup.py` module docstring and the release notes.

Tests (two files at a time, `PYCARET_TEST_TIMEOUT_FACTOR=3`). New tests were run red first: the 4 restore tests and the migration upgrade test failed, and the engine file failed at collection.
- Engine `test_steps_sentence_embeddings.py` + `test_steps_text.py`: 60 passed, 2 skipped. The Hub-resolution tests were replaced by pin tests, and the fixture now fails on any Hub contact.
- `test_migration_text_revisions.py` (new, 4) + `test_backup_restore.py` (now 23): 26 passed on the first run. The one failure was a too-strict assertion about `tarfile.open` pre-reading the first header; after relaxing it, that test passed on rerun.
- `test_recommendation_dismissals.py -k migration` (single-head check): passed.
- `ruff check` and `ruff format --check` are clean on the touched files.

Open items:
- A sha that points at a `refs/pr/*` commit is still accepted when it is given explicitly. This is documented in the module docstring; operators can rely on pins with an empty revision.
- Not done: the review's should-fix items (zip entry-count cap, row cap on upload routes) and an orphan sweep for the plot cache.
- The other packages' migrations also chain on `492abec9d229`, so the merges will need re-chaining.
