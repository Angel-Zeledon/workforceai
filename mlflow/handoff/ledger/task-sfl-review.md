# Review: security package sfl (FL-1 to FL-6)

Reviewed `review-sfl.diff` (base 38ee22fa) against `security-audit.md` P-FL and `task-sfl-report.md`. Read-only.

## Findings check

| ID | Closes the attack class? | Test fails without the fix? | Legit use broken? |
|---|---|---|---|
| FL-1 text revision | Mostly. Only empty or a 40-hex sha passes (`_sentence_embeddings.py` `check_revision_allowed`), checked in `validate_params` (so at compile on every run) and again in `fit`. Safetensors-only loading is added. Gap: a sha that belongs to a `refs/pr/N` commit is still accepted, because the Hub resolves any reachable commit by sha. Safetensors limits the damage, but the third-party-content concern is not fully closed. | Yes. The report says 10 failed before the fix. | Specs with a branch or tag now fail at the next compile and run. See "Saved specs" below. |
| FL-2 decompression and event loop | Partly. Excel (zip directory sum) and Parquet (footer `total_byte_size`) are checked before parsing, and parsing runs in a threadpool. Gaps: no cap on zip entry count; the Parquet figure is the encoded size, so dictionary-encoded strings can still expand; the upload-route Parquet and Excel paths have no row cap (only batch does). | Yes for the 413 bomb test (`test_upload_rejects_a_decompression_bomb`) and the batch caps. The "off the event loop" test is behavioural and plausible. | No. The default of 1 GiB is generous. |
| FL-3 temp pickles | Yes. Loads from `BytesIO`; no temp file. | Yes (the report says 14 of the 16 file-handling tests failed before the fix). | No. |
| FL-4 restore | Yes for tar paths. Absolute paths, `..`, backslash, `:`, NUL and empty components are refused. Symlinks, hardlinks and special files are refused (`isreg`). Case-folded duplicates are refused. A resolve-and-contain check is made on extraction, and byte counts are checked against the header. Everything is validated before the first change. Rollback exists: the DB is one transaction and `_ArtifactSwap.undo` reverses the moves. Gaps: see Issues. | Yes. All 19 tests failed before the fix. Parametrized cases cover dotdot, absolute, backslash, drive, symlink, hardlink, layout and duplicates. | No. The ISO date coercion also fixes a round-trip bug. |
| FL-5 Excel type | Yes. Magic bytes decide (`PK\x03\x04` gives `.xlsx`, OLE2 gives `.xls`, anything else is a 400). The client file name is ignored. Any zip passes the sniff, but the later parse fails with a 400. | Yes. | No. |
| FL-6 plot cache | Yes for trial, experiment, project, workspace and account deletes (pseudo-URI through `purge_objects`). A size cap is added. Purging is after commit and best-effort, so a failed `rmtree` leaves an orphan with no sweep. | Yes. | No. |

### Saved specs with a branch revision (FL-1)

- The message is clear: `revision 'main' is not allowed: use a full 40-character commit sha ... or leave it empty ...`.
- Because `validate_params` runs in `compiler.py:83` on every compile, already-saved specs break at the next run, not only at the next edit. A scheduled or retraining run would fail with no user present.
- Recommendation:
  - Add a data migration. Blank `revision` when it is empty, `main` or `master`, since that equals the default branch the engine resolves anyway.
  - For any other non-sha value, leave the spec and surface the error. Do not guess a sha.
  - If no migration is wanted, document it in the release notes as a breaking change, and check that the UI shows the validation error against the step.
- Fitted pipelines keep their pinned `revision_`; that value is not rechecked after fit. Good.

## Issues

### Critical
None.

### Important
1. `api/backup.py` `_validate_archive` and `_read_dump`: the size limit (50 GiB) is the only bound.
   - `database.json` is read fully into memory with `f.read()`. A member can be tens of GiB of gzip-compressible JSON, so an admin upload can exhaust memory. This is superuser-only, but it is a decompression bomb in the very function this fix hardens.
   - Fix: cap the `database.json` member size separately (for example 1 GiB), and optionally cap the number of members.
2. `api/backup.py` `_ArtifactSwap.undo` and `restore_backup`: if the process dies between `swap.apply()` and `db.commit()`, the artifacts and DB disagree, with `.previous-*` left on disk.
   - There is no startup recovery. The window is small; document it or add a sweep.
   - If `undo` partly fails, it only logs, and the error returned says "left unchanged", which can be false. Say so in the message when `undo` reports failures.

### Minor
1. `datasources/tabular_limits.py` `zip_uncompressed_size`: no cap on zip entry count. A 64 MB zip can hold about a million entries, which costs memory in `infolist()` and openpyxl. Add an entry-count cap (for example 10,000).
2. `tabular_limits.py` `parquet_info`: the footer size is the encoded size. Dictionary or RLE data can expand further. The report already notes this. For the upload routes also consider a row cap, matching `batch_max_rows`.
3. FL-1: a sha that points at a `refs/pr/*` commit is accepted. Consider documenting that, or an optional per-model sha allowlist.
4. `storage/plot_cache.py` `purge_trial_plot_caches`: failures are only logged. An occasional orphan sweep would help; the size cap bounds the damage.
5. `_validate_archive` does not check that artifacts have a sane file count. Related to Important 1.

## Assessment

**Needs fixes** (narrowly: the restore path still has an unbounded in-memory read, and the saved-spec behaviour needs a decision). Everything else is sound.

Must-fix list:
1. Cap the `database.json` member size in restore (and ideally the member count).
2. Decide and implement the saved-spec path for FL-1: migrate empty, `main` and `master` revisions to empty, or record it as a breaking change. Make sure scheduled runs surface the error.
3. Make the restore failure message accurate if `undo` itself fails, and document or sweep leftover `.previous-*` and `.restore-*` directories.

Should-fix: zip entry-count cap, and a row cap for the upload routes.

Test run: `test_backup_restore.py` was started with `uv run --package pycaret-server pytest`; it was slow, so see the final reply for whether it finished.
