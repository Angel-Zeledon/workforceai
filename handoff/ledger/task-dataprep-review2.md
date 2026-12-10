# task-dataprep security re-review (2026-12-07)

Branch `feat/studio-v2-dataprep`, head `18380cc9`, `git diff main...HEAD`. Read-only; no tests run. Paths relative to `services/api/pycaret_server/`.

## Verification of the first review's MUST items

- **M1 preview isolation: fixed (option b).** `dataprep/service.py:130-146` streams the head with `open_upload` + `nrows`; `service.py:203` commits before `engine.run`; `service.py:163-195` has a process-wide `BoundedSemaphore` (non-blocking, 429 `dataprep_busy` with Retry-After); `limits_for(preview=True)` uses `dataprep_preview_timeout_seconds` (service.py:65). Residual: compute is still in the API process and the timeout is cooperative (between steps), so one long pandas call is not interruptible. Acceptable only because M2/M3/M4 now bound the sizes; see MUST 1 below, which re-opens that hole.
- **M2 string growth: only partly fixed.** `expr.py:466-509` (`_text_bound`) bounds nested `replace`/`concat` when old/new are literals, and `_cap_text` (expr.py:874) caps cells at 100 000 chars after the call. The bypass is in MUST 1.
- **M3 pivot: fixed.** `engine.py:573-577`: `drop_duplicates(subset=idx)` group count, `_precheck_cells(groups, len(idx)+width)`, then `dropna=True`. No cartesian product.
- **M4 pre-checks: fixed.** `_precheck_cells` (engine.py:248) is called in join (engine.py:755, from `_estimate_join` rows x columns), as-of (907), unpivot (605), union (639), pivot (574). `estimate_mb` samples 500 head + 500 random (engine.py:169-185).
- **M5 quotas/demo: fixed.** `service.py:_plan_checks` calls `demo.check_dataset_quota` and `plans.check_storage_left(size - old_size)`. `demo.py` adds POST data-prep, PUT recipe, POST recompute to `RESTRICTED_ROUTES`; the template paths match the routes in `api/data_prep.py:154,208,251` (parameter names `workspace_id` / `data_source_id` agree). Demo can still preview (read-only, rate limited, semaphore-bound): acceptable.

## Other diff checks (no new issue unless listed under MUST)

- Sandbox: still no eval/exec/compile; `.` and `__` rejected; closed function table; `replace` needs non-empty string old/new at run time (expr.py:862) so the empty-pattern amplification is closed; `regex=False`.
- Path/storage: derived files use `upload_key`; reads go through `open_upload` -> `_checked_uri` (workspace-checked). No user text in paths.
- SQL: ORM only, no raw SQL, no new connection kind (`derived` reuses the CSV driver, not registrable by callers).
- Cross-workspace: `resolve_inputs` checks `ds.workspace_id == workspace_id` on create, recipe update and build (service.py:84-87); writer role required for create/recipe/recompute; membership for preview/derivation. S3 (lineage readers without a workspace filter) is still open but holds by invariant: SHOULD.
- Child process: no `preexec_fn`; limits applied in `build_main.apply_limits` (AS, FSIZE, CPU); env is an allow-list prefix plus drop-list plus secret-name markers (service.py:652-726); storage keys only for a remote store; `PYCARET_ENVIRONMENT=dev` in the child does not open any network surface (it serves nothing). The child still gets `PYCARET_DATABASE_URL` (owner decision, noted in the fix report). `_kill_group` only kills a live child.
- update_recipe: `require_not_building` runs before mutation (data_prep.py:241).

## MUST

1. **`replace` growth bound ignores a computed `new` text: static bound can be bypassed, and the first call is only checked after it allocates.** `expr.py:490-497`: the factor `r` is computed only when both `old` and `new` are `Str` nodes; for any other `new` (e.g. `concat('<64 chars>','<64 chars>',...)`, about 14 literals fit in the 1000-char formula limit, so `new` is about 900 chars) `r = 1`. At run time (expr.py:859-864) `replace` accepts any scalar string for `new`. Result: `replace(x, 'a', concat(L64, L64, ... x14))` multiplies each cell by about 900 while the static check reports factor 1; nesting is not bounded either. `_cap_text` only runs after `s.str.replace` has built the whole Series, so in the preview (in the API process, 20 000 rows) one call can allocate 20 000 x 90 000 chars (about 1.8 GB), with no RLIMIT. Fix: in `_text_bound` for `replace`, require `old` and `new` to be `Str` literals (reject otherwise with `dataprep_expr_too_complex`/type error at parse time, matching the run-time rule at expr.py:862), or take `r = max(1, ceil(new_const_bound / len(old)))` using `_text_bound(new)`; and in `_cap_text`-style fashion estimate before the call (`s.str.len().max() * r` against `MAX_CELL_CHARS`, and rows x that against a byte budget) so the allocation is refused before it happens. Add a test with the `concat` `new` above in test_dataprep_expr.py.

## SHOULD (not blocking)

- S-a. Input width is not capped on read: a CSV with millions of header columns is parsed by `read_csv` (service.py:142) before any column cap. Check `max_columns` right after read (or `usecols`/`nrows` on header) and fail with `dataprep_columns_over_cap`.
- S-b. Preview compute stays in-process with a cooperative timeout; consider moving to the child later.
- S-c. S3 (workspace filter in `derivation()`/`upstream_ids()`), S5 (admit race), S9 (memory-kill reason) remain open, as the fix report says.
- S-d. Single global 2-thread executor is FIFO across tenants (already noted).

VERDICT: FIX
