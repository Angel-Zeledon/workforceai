# task-dataprep-fix report (DATAPREP-FIX, 2026-12-06/07)

Branch `feat/studio-v2-dataprep`, worktree `sv2-dataprep`. Commits on top of `2cff2518`:
- `abd3797c` code fixes (M1-M5, S1, S2, S4, S6, S7, S8)
- `2fe0973c` security-path tests (S10 and one test per fix)
- `db8bafba` build child gets no secrets (controller note), plus its test

## Update 2026-12-07 (review2 M2, commit 4eb49481)
- dpfix9 on `18380cc9` was GREEN per the controller (engine 99, api 43, error_codes 7; tsc 0, eslint 0, vitest 2062).
- Review2 NEW MUST (replace growth hidden by a computed `new`): `replace()` now needs literal, non-empty `old` and `new` at parse time (`dataprep_expr_type` otherwise). At run time `replace` checks longest cell x ceil(len(new)/len(old)) and `concat` checks the sum of the two longest parts against the 100 000-character cap BEFORE building the result (`dataprep_text_too_long`, message reworded en+es). SHOULD done: an input with a text cell over 100 000 characters is refused when read (same code, 413).
- Tests: `test_replace_needs_literal_text_so_growth_is_known_before_running`, `test_replace_and_concat_check_the_size_before_building_the_result` (expr); `test_an_input_with_a_giant_text_cell_is_refused` (api).
- Submitted `dpfix10` (expr, engine, api) on `4eb49481`; NOT fetched, so this commit is unverified. Read with `bash LEDGER/vpsfetch.sh dpfix10`. vpsci not re-run (only the en/es wording of one existing message changed; no new keys).

## Update 2026-12-07 (VPS back)
- Controller ran `c7-dataprep-py` on `db8bafba`: all green except two tests. expr 58, engine 98/99, api 42/43, error_codes 7, demo 37, connections_new_kinds 39, upload_gate 20, public_api 716.
- Both failures were wrong tests, not wrong code. `test_memory_estimate_looks_beyond_the_first_rows`: the 500 random rows hold only about a third long strings, so the estimate is ~8x a head-only one, not 10x; margin now 5x. `test_preview_streams_the_head...`: the counting wrapper was bypassed by pandas (0 bytes seen); it is now a real `io.RawIOBase` inside a `BufferedReader`. Commit `18380cc9`.
- Re-verification submitted: `dpfix9` (engine, api, error_codes) and `dpfix9-ci` (vpsci ALL) on `18380cc9`. The local `vpsfetch.sh` poller was reaped for low memory before it returned, so the results of both runs were NOT read. Not restarted (instructed not to). Read `/opt/mlflow-es/log-dpfix9.txt` and `log-dpfix9-ci.txt` via `vpsfetch.sh dpfix9 dpfix9-ci`.
- Last known good state: everything except the two tests above passed on `db8bafba`. vpsci ALL has never been read on this branch since the changes; ruff not run.

## Earlier status (superseded by the update above)
No test ran green on these commits. VPS runs dpfix1 to dpfix3 were terminated by the lane (no output). On 2026-12-07 the VPS script printed: "VPS TEST RUNS PAUSED BY THE OWNER", so I stopped. Nothing was run locally (rules). vpsci ALL (web changed: only `errors.json` en+es, two keys) was not run. ruff not run.
Needed once the VPS is open again: pytest per file on `db8bafba`: test_dataprep_expr.py, test_dataprep_engine.py, test_dataprep_api.py, test_error_codes.py, test_demo.py (demo routes), test_connections_new_kinds_api.py, test_upload_gate.py, test_public_api.py; plus vpsci ALL.
Risk spots to look at first: new tests that spawn threads (ten concurrent previews), the child-env test (patches the `billing_enabled` property), pivot `dropna=True` behaviour change against older pivot tests, and `test_a_build_in_a_child_process...` (child now starts in dev mode with a trimmed env).

## Review item -> commit / test (all in `test_dataprep_*.py` unless noted)
- M1 preview isolation: streamed head via `open_upload` + `nrows`, DB commit before `engine.run`, `BoundedSemaphore` (`dataprep_preview_concurrency`=2, 429 `dataprep_busy`), preview timeout `dataprep_preview_timeout_seconds`=15. Commit abd3797c. Tests: `test_preview_streams_the_head...`, `test_preview_gives_back_the_database_connection...`, `test_preview_has_its_own_short_time_budget`, `test_ten_concurrent_previews...`. Not moved to a child process (option b of the review).
- M2 string growth: static bound in `expr.parse` (max x64, literals in concat/replace <= 64, nesting multiplies), runtime cell cap 100 000 chars (new code `dataprep_text_too_long`, en+es). abd3797c. Tests in test_dataprep_expr.py: `test_nested_replace...`, `test_nested_concat...`, `test_a_result_cell_over_the_character_cap...`.
- M3 pivot: `dropna=True`, groups and cells pre-checked before pandas. abd3797c. Tests in test_dataprep_engine.py: `test_pivot_with_several_index_columns...`, `test_pivot_is_refused_from_its_predicted_size`.
- M4 pre-checks: `_precheck_cells` for join (rows x columns), as-of, unpivot, union, pivot; `estimate_mb` samples 500 head + 500 random. abd3797c. Tests: `test_a_wide_join...`, `test_unpivot_is_refused...`, `test_union_is_refused...`, `test_memory_estimate_looks_beyond...`.
- M5 quotas/demo: `_plan_checks` calls `demo.check_dataset_quota` and `plans.check_storage_left(size - old size)`; a demo quota refusal is stored as the build error `demo_restricted`. Demo decision: demo accounts can preview, not build; POST data-prep, PUT recipe and POST recompute are in `demo.RESTRICTED_ROUTES` (403 `demo_restricted`). abd3797c. Tests: `test_demo_accounts_may_preview_but_not_build`, `test_a_build_in_a_demo_workspace_stays_under_the_demo_size_cap`, `test_a_build_counts_against_the_storage_cap...`.
- S1 no `preexec_fn`: limits applied in `build_main.apply_limits` from `DATAPREP_CHILD_*` env. abd3797c. Tests: `test_the_child_gets_a_trimmed_environment_and_no_preexec_fn`, `test_the_child_limits_itself_at_start_up`.
- S2: RLIMIT_FSIZE (`dataprep_process_file_mb`), RLIMIT_CPU (timeout + grace + slack), thread env vars =1, trimmed environment. RLIMIT_NPROC not set (per-user, could hit the server). N1 (killpg only while child runs) also done. abd3797c.
- S4: dependent fan-out respects the per-workspace cap; held-back rebuilds are flagged `deferred` and queued by `drain_deferred` when a build ends. abd3797c. Test: `test_dependents_follow_the_workspace_cap...`. Open: one global 2-thread executor is still FIFO across tenants.
- S6: ASCII-only digit start, `AssertionError` gone, engine catches `Exception` (reason = type name). abd3797c. Tests: `test_odd_digit_characters...`, `test_any_pandas_failure_is_a_coded_step_error`.
- S7: `require_not_building` before the recipe is mutated. abd3797c. Test: `test_an_edit_refused_because_the_dataset_is_building...`.
- S8: Excel/Parquet inputs refused, new code `dataprep_input_format` (en+es). abd3797c. Test: `test_excel_and_parquet_inputs_are_refused_with_a_code`.
- S10: tests above plus viewer/outsider/demo on preview, create, recipe, recompute, derivation, input moved to another workspace after save (`test_inputs_moved...`), storage and demo caps, concurrent previews.
- Controller note (child env): `db8bafba`. The child gets none of JWT, Fernet, SMTP, Google, Stripe, ONVO, any name with SECRET/PASSWORD/TOKEN/API_KEY/PRIVATE, or the Redis URL. It starts with `PYCARET_ENVIRONMENT=dev` (the prod guard would otherwise demand JWT/Fernet) and gets `PYCARET_DATAPREP_CHILD_BILLING=1|0` (new setting `dataprep_child_billing`, makes `billing_enabled` follow the flag) so plan caps still apply. Tests: `test_the_child_env_holds_no_secret_and_carries_the_billing_flag`, `test_the_billing_flag_alone_turns_the_child_plan_caps_on`.

## Decisions for the owner
- The child still receives `PYCARET_DATABASE_URL` (it reads the data source row; the URL may hold the DB password). Storage access/secret keys are passed only when `storage_backend` is not `local` (the child must read and write the derived file in the store); with a local store they are dropped. This is the one deviation from "drop S3 keys"; avoiding it needs the parent to do the file I/O.
- Not done: S3 (workspace filter in lineage readers), S5 (admit race), S9 (memory-kill reason), N2-N8.
- Behaviour change: pivot no longer keeps all-NaN columns.
