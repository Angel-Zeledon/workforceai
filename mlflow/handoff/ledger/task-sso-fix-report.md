# SSO fix report

Submitted sso-py3 and sso-ci2 (commit c72424cd), awaiting controller.
sso-py2 (commit 37bb8541, test-only fix) was submitted earlier and is now STALE: controller can cancel it.

## Fix 1: red tests (shared cause)
Tests used emails on the reserved `.test` TLD; pydantic EmailStr returns 422, so /auth/sso/start, /auth/login never reached SSO code. Tests now use acme.io / other.io. (Inferred from code; the log had no tracebacks.) Unrelated failures seen in the old log, not touched: test_security_auth_sessions::test_legacy_stored_empty_scopes_are_read_only ('track' scope), test_security_audit_secrets compose.yml missing on the runner.

## Review MUST items (task-sso-review.md)
1. Enforcement lockout: password_login_blocked now applies only when the user's email domain is an effective SSO domain of that workspace, or the user has that workspace's oidc identity. Test: invited outside-domain member can still log in.
2. Audit scope: members' no-workspace rows limited to auth.login.success/failure and auth.sso.login.success/failure, and only created at/after the member joined. Tests in test_audit_export.py.
3. Domain claim: DECISION for owner: operator allowlist env `PYCARET_SSO_ALLOWED_DOMAINS` (comma list, new setting `sso_allowed_domains`), default empty = no domain can be enabled (error sso_domain_unverified 422, en+es strings). Enforced at save, discover/start, callback and enforcement (effective_domains). DNS TXT proof NOT implemented (would need a resolver dependency). Also: a linked SSO identity is refused (sso_account_exists) once the account has a password or another provider identity. Operators must set the env var in compose/prod for SSO to work (not yet added to any compose or docs file).
4. Callback: non-ASCII state (compare_digest on bytes), undecryptable secret, and any stray TypeError/ValueError/RuntimeError/KeyError become coded redirects with the failure audit row and cookie cleanup.

## SHOULD items done
- project_admin cannot change SSO settings or audit retention (new `_require_owner_or_admin` in api/workspaces.py).
- Audit export and workspace key revoke are SESSION_ONLY (scopes.py); test added.
- Changing issuer or client_id deletes that workspace's oidc identities; test added.
Not done: rate limit on PUT /sso and /sso/test, domain uniqueness table, retention floor for sso/audit events, session revocation on enforce.

## Unverified
Nothing run locally; new tests (test_sso.py, test_audit_export.py) are untested until sso-py3 reports. The AuditLog row construction in the new audit test is a guess at required columns.

## Round 2 (sso-py3 results)
sso-py3: test_sso 5 failed, test_audit_export 1 failed; the rest green except the old unrelated test_security_auth_sessions ('track' scope). Fixed in commit d5ca4d4c, resubmitted test_sso, test_audit_export, test_error_codes as sso-py4, awaiting controller:
- Audit payload key `secret_changed` was scrubbed to REDACTED by the audit scrubber: renamed `credential_changed` (code + test).
- Test helper sign_in: a claims `email` override collided with the start-email parameter (422); parameter renamed.
- test_domain_dropped...: now begins the flow before the operator list changes.
- Audit export: SESSION_ONLY was too strict (workspace-bound keys exporting is an intended, tested feature). Now personal (unbound) keys get 403 in the route; bound keys still export. Key revoke stays SESSION_ONLY.

## Round 3 (sso-py4 results), submitted sso-py5, awaiting controller
- Audit payload: the scrubber redacts any key containing "credential" too, so `credential_changed` was still masked. Renamed to `idp_auth_changed` (checked against redaction.py patterns: no secret/token/key/password/credential substring).
- test_api_keys_cannot_export_or_revoke_workspace_keys: the test is mine (written in round 1), not older. It minted a key bound to the workspace and expected 403 on export, which contradicts the older, deliberate test_workspace_bound_key_can_export_its_workspace_only (bound keys may export; sign-in and retention stay session-only). Decision: keep the existing documented feature and the safer part of the review: a PERSONAL (unbound) key, which reaches every workspace of its user, is refused for export and for key revoke. The test now mints an unbound key. If the owner wants bound keys refused too, add an explicit export scope; that is a product call, not done.
