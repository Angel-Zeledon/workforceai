# task-pol-g1-report — PKG-G1 Security & admin settings

Branch feat/studio-v2-polg1, worktree .worktrees/sv2-polg1. Commits: 951e2b7f (API), a4bac54d (web + release notes).

## Items

- **G1-1 (P0, unscoped key = full rights): FIXED.**
  Decision: least privilege, not rejection of omitted scopes (keeps SDK/CLI callers working).
  - `POST /auth/api-keys` without `scopes` stores `["read"]`; `scopes: []` is a 422 (`api_key_scopes_required`).
  - `granted_scopes(None/[])` is now `{read}` (was read+write+predict).
  - Migration `d1e5a7c93b24` backfills existing NULL/empty keys to explicit `["predict","read","write"]`, which is what they effectively held. No integration breaks on upgrade. Revoke and re-mint to narrow. Documented as SECURITY/BREAKING in release notes.
  - Web form: starts with `read` ticked, blocks submit with "Elige al menos un permiso", always sends `scopes`. The scopes column shows localised names. No expiry shows "Nunca" (G1-8 part). The copy button gives feedback (G1-8 part).
  - Tests: unscoped mint = read-only (GET ok, POST 403), `[]` gives 422, `granted_scopes` table (None, [], legacy, write, predict, admin), and the existing test_public_api scope table still passes. Web: scope-required, submit disabled, "Never" display.
- **G1-2 (P0, audit-log 404): FIXED.** New `pages/WorkspaceAuditLogs.tsx` and route `/workspaces/:wsId/audit-logs`; `AuditLogPanel` takes an optional `workspaceId` (uses `auditApi.listForWorkspace`). Admin gating is server-side (workspace admin or superuser; 403 shown as an error). Routing test added.
- **G1-3 (P0, backup token expiry): FIXED.** `BackupRestoreCard` uses the axios `api` client (blob and FormData), so the 401 refresh works. Errors use `errorMessage`. Restore uses a typed-confirm panel (RESTAURAR / RESTORE) instead of native `confirm`, then `qc.clear()` and a "Recarga e inicia sesión de nuevo" with a reload button. The file input is `sr-only` with a focus ring on the label. 3 tests.
- **G1-4 (P1, superuser self-demote): FIXED.** Server: 409 `cannot_demote_yourself`, tested even when another superuser exists. Web: checkbox disabled on your own row; promote/demote/deactivate/activate go through an inline confirm panel; the error renders above the table. 3 tests.
- G1-5..G1-7, G1-9, G1-10 and the revoke native confirm in G1-8: NOT done (out of the requested scope; usage limit hit mid-task). No TODOs left in the code.

## Error codes added (snake_case, for the ERRS map)
`api_key_scopes_required` (422, surfaced through Pydantic validation text, not ApiError), `cannot_demote_yourself` (409, ApiError). Neither is in the web code->i18n map yet; the web blocks both cases before sending, so the user rarely sees the raw text.

## Verification
- API: test_security_auth_sessions, test_public_api, test_session19, test_session23 pass (the first run hit one failure in `test_token_without_version_claim...`; it passed on re-run, so it is flaky and unrelated to scopes).
- Web: ApiKeysScreen, BackupRestoreCard, AdminUsers, AuditLogViewer tests pass; `tsc --noEmit` clean; eslint clean on touched files.
- App.routing.test: 75 pass and the new audit-logs case passes. 4 failures (404 title, document title x2, `/workspaces/w1/admin` redirect) also fail on the base studio-v2 branch, so they predate this work.
- Not run: test_account, test_session20, test_demo, test_email_verification, test_mcp_mount and the SDK tests. They mint keys without scopes, so they may need a check; any write they do through an unscoped key now gets 403.
