# task-sweep-a report (SWEEP-A, 2026-12-07)

Branch `feat/studio-v2-sweep-a` (worktree `sv2-sweep-a`) on INT19 `3424da9b`. Status: submitted `swa-py1` (dataprep api/engine/expr, compliance, external_deployments, demo, error_codes) on `df8b83a6`, awaiting controller. Nothing was run locally. Web not changed (no new error codes), so no vpsci.

## EUPACK (commit bc2789ef, tests in test_compliance.py)
- Audit-log every export: `compliance.records_export` (format, range, rows, truncated) and `compliance.model_card_export` (json/pdf) written as `AuditLog` rows after the access check. Test: `test_record_export_and_model_card_exports_are_audited` (refused export leaves no row).
- Nested masking: `mask_rows` matches a masked name at any depth of dicts/lists (case-insensitive), dotted paths (`customer.address.street`), depth > 20 is masked wholesale. Tests: `test_masking_reaches_nested_keys_and_dotted_paths`, `test_export_masks_nested_keys_in_old_rows`.
- External deployments: GET/PUT `/external-deployments/{id}/record-keeping` and GET `/external-deployments/{id}/records/export` (admin for write/export, member for read; same validation, caps, audit, rate limit; demo-restricted). Ingestion already read these settings. Tests: `test_external_deployments_can_configure_masking_and_retention`, `test_demo_cannot_change_external_record_keeping_or_export`.
- Not done: SHOULD 4 (mask `output`), 5 (PUT full replace), 6 (dead check).

## DATAPREP (commit df8b83a6, tests in test_dataprep_api.py)
- S3 lineage: `derivation()` treats a foreign-workspace input as missing and never names it; `upstream_ids(..., workspace_id=)` skips foreign sources. Test: `test_derivation_never_names_a_source_of_another_workspace`.
- S5 admit race: `enqueue_build(enforce_cap=True)` re-counts after marking building; the over-cap request is put back, its job deleted, 429 `dataprep_busy` (create also deletes the stray draft). Used by create, recipe update, recompute. Test: `test_parallel_requests_that_all_passed_admit_cannot_exceed_the_cap`. Note: on recipe update the new recipe stays saved when the rare race refuses the build.
- S9: child ending with `exit 1`, `exit -9` or `exit 137` and no error of its own gives `dataprep_memory_over_cap` (cap in params); timeout unchanged; other exits keep `dataprep_step_failed`. Test: `test_a_child_killed_at_the_memory_ceiling_reports_the_memory_cap`; the older timeout test now uses `exit 3` for the generic case (its `exit -9` expectation was the S9 bug).
- S-a: header checked (and column count after read) before parsing, `dataprep_columns_over_cap` 413. Test: `test_an_input_with_too_many_columns_is_refused_before_it_is_parsed`.
- Not done: S-b (preview in child), S-d (global FIFO executor), N2-N8.

No new error codes (all reused), so test_error_codes needs no web change.

## Update: swa-py1 failed (SyntaxError in dataprep/service.py: a newline escape was lost in a string literal, so every test importing it errored). Fixed in a follow-up commit; resubmitted as swa-py2 (same files), submitted, awaiting controller. swa-py1 results are void.

## Update 2: swa-py2 had 3 real failures. (1) code bug: the S5 re-count excluded the new build when is_stale_build was patched/true, giving 429; the just-marked build now always counts. (2) test fixture lacked created_by. (3) test miscounted: 4 rows seeded, range from the second = 3; code audits correctly. Fixed, resubmitted dataprep_api + compliance as swa-py3, submitted, awaiting controller.

## Update 3: swa-py3 left one failure, a wrong assertion in my S3 test (upstream_ids correctly returned the two real same-workspace inputs; the test expected an empty set). Test now asserts the foreign id is absent. Resubmitted test_dataprep_api.py as swa-py4, submitted, awaiting controller.
