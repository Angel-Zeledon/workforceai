# task-eupack report (EU compliance pack)

Branch feat/studio-v2-eupack, worktree sv2-eupack, final head ece4dfa3 (on top of 5a6c717d). Design: design-eupack.md.

## Built (all committed)
- Table `deployment_compliance` + alembic e8b2d4f6a1c3 (reversible), plan cap `max_record_retention_days`.
- API tag `compliance`: GET/PUT compliance, risk questionnaire + PUT risk (EU AI Act self-assessment, EUR-Lex links), model card JSON + PDF (en/es), PUT record-keeping (admin), streamed capped CSV/JSONL export (admin). Demo blocks record-keeping PUT and export. Error codes en+es.
- Record keeping wired into predict path (`_log_sample`, outputs) and external ingestion; masking before storage; daily retention job `schedule_record_retention`.
- Web: deployment "Compliance" tab (model card, risk, records), en+es, HelpTips, vitest file.
- Site: `security/trust` page en+es, nav entry, DPA templates (md, en+es) marked "template, review with counsel". Site build is NOT covered by vpsci and was not built.

## Verification
Run r2 on head 5a6c717d (before the last fix commit):
- pytest: test_compliance 21 passed / 1 failed; test_error_codes 7 passed; test_demo 37; test_deployment_endpoint 9; test_billing 26 (+12 skipped); test_pred_schedules 37; test_security_deploy_authz 25; test_external_deployments 19 passed / 1 failed.
- vpsci ALL: tsc 0, eslint 0, vitest 2076 passed, 2 failed (225 files).
Failures and fixes:
1. test_export_cap_range_and_errors: hit the export rate limit (5/10 min) because the test makes 6 calls. Test fixed (env PYCARET_RATE_LIMIT_RECORD_EXPORT=50) in ece4dfa3.
2. CompliancePanel "admin save record keeping": label query matched twice. Test now uses getByRole textbox (ece4dfa3).
3. ExperimentDesignerModal test: unrelated to this branch (not touched), not investigated.
4. test_external_deployments::test_non_finite_values_reject_only_that_record (accepted 3, expected 1): my diff does not touch the non-finite validation (api/external_deployments.py line ~478), so it looks pre-existing on the merged base, but I did NOT confirm it on the base.

## NOT VERIFIED
The VPS test runs were paused by the owner (2026-12-07, StockAI production slowed). The fixes in ece4dfa3 (items 1 and 2) were never re-run, so test_compliance, test_error_codes and CompliancePanel.test.tsx are unverified on the final head; the final vpsci ALL on ece4dfa3 was not run. Re-run when VPS tests are allowed again (labels r2 to r6 are used).

## Owner decisions (see design-eupack.md open questions)
Hosting location, subprocessors, privacy contact are placeholders on the site; DPA needs counsel review; default stays "log everything, keep forever"; retention caps 30/365/1095 days are placeholders; masking is irreversible `***`; questionnaire wording needs counsel check.
