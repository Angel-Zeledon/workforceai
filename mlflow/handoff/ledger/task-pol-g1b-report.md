# POL-G1b report (branch feat/studio-v2-polg1b, not pushed)

Commits: 384e6e83 (i18n, pre-existing), 85cd7349 (tests: write-scoped keys), 9497e488 (api: audit user_email, admin users q+total), d196c364 (web G1-5..G1-10).

Items: G1-5 user_email in AuditLogRead + UI; G1-6 Secrets (errorMessage, remove error, ConfirmDialog, translated kind); G1-7 QueueAdmin per-section error cards; G1-8 ApiKeys (scope labels, Never, copy feedback, ConfirmDialog); G1-9 audit debounce, offset paging, TZ label; G1-10 users search+server paging, NotFound for non-admins. All done.
Unscoped-key test fix: done (session19/20/21/23, demo, email_verification, mcp_mount, account, sdk integration).
Fixed on resume: invalid "\%" escape in admin.py LIKE escaping; AdminUsers test used findByText on duplicate email text.
ConfirmDialog: feat/studio-v2 only has TypedConfirmDialog (type-the-name); kept the new plain ConfirmDialog (built on shared Dialog).

Tests: pytest s19+s20 24 passed; s21+s23+account 43 passed; demo+email_verification+mcp_mount 67 passed; sdk integration 1 passed. tsc clean; eslint clean on touched files; vitest 5 files all pass (ApiKeys 8, AdminUsers 7 after fix, Audit/Queue/Secrets pass). ruff: 9 pre-existing errors in untouched files only; touched files clean.
Leftovers: none known. ruff findings in bugbash/harness.py, google_auth.py etc. are pre-existing.

## Fix round 1

- Merged feat/studio-v2 (clean, no conflicts).
- Added services/api/tests/test_admin_users_search_audit_email.py (9 tests): q substring on email/name, %/_/backslash literal, total with paging, bounds 422, 403 non-superuser; user_email on /admin/audit-logs and workspace audit-logs (present, null for no user, forbidden cases).
- list_users limit/offset now Query(ge=1,le=500)/Query(ge=0).
- errors.json payment_provider_not_enabled uses {{provider}} (en, es); raise-site param is provider.
- Verified: new tests 9 passed, test_error_codes 7 passed, ruff check+format clean, typecheck clean, AdminUsers.test.tsx alone 7 passed.
