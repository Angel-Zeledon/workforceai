# Task INT16: test report (feat/studio-v2-int16, head 65935891)

Worktree: .worktrees/sv2-int16. All runs on the VPS through vpspy.sh (pytest, committed HEAD) and vpsci.sh (web). Raw logs: i16-i16a.log, i16-i16b.log, i16-i16c.log, i16-i16web.log, i16-i16a2.log (same folder).

## Totals per file (head 65935891)

| Run | File | Passed | Failed |
|---|---|---|---|
| i16a | services/api/tests/test_tracking.py | 42 | 0 |
| i16a | services/api/tests/test_tracking_compat.py | 11 | 0 |
| i16a | services/api/tests/test_tracking_hardening.py | 44 | 1 |
| i16a | services/api/tests/test_upload_gate.py | 21 | 0 |
| i16b | services/api/tests/test_public_forms.py | 101 | 0 |
| i16b | services/api/tests/test_public_api.py | 742 | 0 |
| i16b | services/api/tests/test_demo.py | 37 | 0 |
| i16b | services/api/tests/test_error_codes.py | 7 | 0 |
| i16c | services/api/tests/test_audit_body_streaming.py | 13 | 0 |
| i16c | services/api/tests/test_admin_users_search_audit_email.py | 9 | 0 |
| i16c | services/api/tests/test_security_audit_secrets.py | 28 | 1 (environment) |
| i16c | services/api/tests/test_migration_text_revisions.py | 4 | 0 |
| i16web | vpsci ALL: tsc | exit 0 | |
| i16web | vpsci ALL: eslint | exit 0 | |
| i16web | vitest | 2071 (224 files) | 0 (2 skipped) |

## Failures

1. REAL: services/api/tests/test_tracking_hardening.py::test_a_registered_onnx_model_is_not_deployed_or_served_once_onnx_is_off
   First error line: `E       assert (400 == 409)`. Response body: `prediction failed: 409: Registering ONNX models from code isn't available yet on the hosted service`, code `prediction_failed_exc`. The coded 409 is wrapped into a 400 in the predict path. Not flaky per the controller's analysis.
   - Fixed by the controller in commit 500fd5da on feat/studio-v2-int16 (not verified by me).
   - Rerun i16a2 (single file) was started on the OLD head 65935891, so its result tests the old code and is not a verification of the fix. Its log is i16-i16a2.log; it was not read before this report.
   - The controller is re-running this file under label i16fix.

2. ENVIRONMENT: services/api/tests/test_security_audit_secrets.py::test_compose_ships_no_jwt_secret_and_closed_signup
   First error line: `FileNotFoundError: [Errno 2] No such file or directory: '/w/compose.yml'`. The VPS archive (vpspy.sh git archive) does not ship compose.yml. Same failure recorded in task-auditfix-report.md, so it is not a product regression.

## Not run / not verified
- Only the files listed above were run. Other audit/hygiene-related files from the auditfix report (backup_restore, batch_predictions, careless_requests, data_sources_uploads_api, deployment_endpoint, session21, security_upload_workspace, academy_auth) were not in this run set.
- The academy_auth NUL-stripping failure noted in task-auditfix-report.md (possibly already failing on main) was not checked here.
- No runs on main were performed.
