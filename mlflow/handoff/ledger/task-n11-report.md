# N11 report: Account + Platform admin hubs

Branch feat/studio-v2-n11, commit e6c1b093.

## Changes
- `AccountSettings.tsx`: hub with PageHeader v2 (title + meta) and URL tabs. Tab ids (`?tab=`): `profile` (default), `api-keys`. The "manage API keys" link card was removed.
- `ApiKeysScreen.tsx`: now exports `ApiKeysPanel` (tab body, no header). `ApiKeysScreen` stays as a `<Navigate replace>` to `/account?tab=api-keys`. The create form has a Scopes fieldset (`predict`, plus `admin` for superusers only). The one-time token panel shows `X-API-Key: <key>`.
- `AdminUsers.tsx`: hub (superuser-only gate, PageHeader v2, tabs). Tab ids: `users` (default), `audit`, `queues`. `UsersPanel` is internal.
- `AuditLogViewer.tsx` exports `AuditLogPanel`; `QueueAdmin.tsx` exports `QueuePanel`. Both lose their own headers, breadcrumbs and BackButton. The old exports `AuditLogViewer` and `QueueAdmin` are redirects to the tabs.
- i18n en+es: `account.tabs.*`, `admin.hub.*`, `settings.apiKeys.{usageHint,scopesLabel,scopesHint,scope.*}`.
- Tests: `ApiKeysScreen.test` and `AuditLogViewer.test` now target the panels. New `AccountAdminHubs.test.tsx` covers tabs, the superuser gate and the scopes payload.

## For N2 (App.tsx and registry)
- Tab ids: `/account?tab=profile|api-keys`; `/admin/users?tab=users|audit|queues`. The hub for admin lives at `/admin/users`, since the registry has no `/admin` route.
- The legacy components redirect on their own (`/account/api-keys`, `/admin/audit`, `/admin/queues`), so N2 can either keep them mapped or replace them with `<Navigate>` redirects.
- The registry still lists `account.apiKeys`, `admin.audit` and `admin.queues` as separate routes. Collapsing them (or pointing them at the tabs) is N2's call.

## Verification
- vitest (4 files: AccountAdminHubs, AccountSettings, ApiKeysScreen, AuditLogViewer): 20/20 pass. Run with `--pool=forks --no-file-parallelism`. With `singleFork` the DOM leaks between tests, which gave false failures.
- `tsc -b --noEmit`: clean. eslint on the 6 touched files: clean.
- `npm run build` was NOT run (memory).
- node_modules is a junction to another worktree's install (`sv2-p1`), not committed.

## Outside the file set
None.

## Open questions
- Scope semantics (no boxes checked means `scopes` is omitted, i.e. the server default) are assumed from the DEVAPI brief.
