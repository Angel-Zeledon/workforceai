# Task 13 report: Account settings

Branch feat/studio-v2-t13.

## API (services/api)
- PATCH /auth/me (display_name), POST /auth/change-password (current check, 422 for <10 or >72 bytes via shared _check_bcrypt_len; body refresh_token identifies the surviving session, omitted = all sessions revoked), GET /auth/me/export (metadata only, no snapshot URIs/secrets), DELETE /auth/me (confirm_email, 409 if sole admin of a workspace with other members; deletes sole-member workspaces, removes memberships, revokes sessions + API keys, clears password, email -> deleted-<id>@invalid, is_active false).
- Security fix: audit SCRUB_FIELDS now includes current_password/new_password (audit middleware logs these routes automatically).
- Tests: services/api/tests/test_account.py (14) + test_signup.py pass (30 total).

## Web
- /account page (AccountSettings.tsx), Account link in user menu, authApi methods, 6 vitest tests. typecheck, lint, 189 tests, build pass.

## Concerns
- Existing ruff I001 in tests/test_pipeline_specs_models.py (not mine).
- Under SQLite without FK pragma, sole-workspace deletion relies on the same cascade as DELETE /workspaces/{id}.
- Data created by the user in shared workspaces stays, attributed to the anonymised user.

## Release notes text
ADDED: /account page and auth endpoints (PATCH /auth/me, POST /auth/change-password, GET /auth/me/export, DELETE /auth/me) backing the privacy rights; FIXED: audit log now redacts current_password/new_password.

## Fix round 1
Changes:
- New services/api/pycaret_server/storage/purge.py: collect_workspace_objects (data-source uploads, dataset snapshot/sample URIs, pipelines, registered-model versions, trials, notebooks, batch-prediction files, run artifacts) + purge_objects (best-effort, logs failures, only deletes files under the artifact root or s3/gs URIs; DataSource config.source == "sample" and datasets derived from it are skipped). Used by DELETE /auth/me and DELETE /workspaces/{id}, called after commit.
- Same-password change rejected (422); confirm_email added to audit scrub list; deleting the last active superuser refused (409).
- AccountSettings.test.tsx restores URL.createObjectURL/revokeObjectURL in afterEach.
- New tests: PATCH /me ignores email/is_superuser/is_active; same password; last superuser; audit scrub; files erased on account deletion and workspace delete, samples (outside and inside artifact root) untouched.
Commands: uv run --package pycaret-server pytest services/api/tests/test_account.py services/api/tests/test_signup.py -q -> 36 passed; ruff check/format clean on touched files; vitest AccountSettings 6 passed; typecheck and lint clean.
Release-notes addendum: access tokens remain valid until they expire after account deletion or password change (only refresh sessions and API keys are revoked); content created in shared workspaces stays attributed to the anonymised user.
